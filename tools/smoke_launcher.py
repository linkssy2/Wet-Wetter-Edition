"""Exercise WET's real Windows entry points privately, without the replay host."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
import _winapi

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke import BUILD, ROOT, TESTS, Startup, Process, check, copy_seed, digest, kernel, user

for name in ("CreateJobObjectW", "OpenProcess", "OpenMutexW", "CreateToolhelp32Snapshot"):
    getattr(kernel, name).restype = w.HANDLE


class Module(c.Structure):
    _fields_ = [("size", w.DWORD), ("identifiers", w.DWORD * 4), ("base", w.LPVOID),
                ("length", w.DWORD), ("module", w.HMODULE), ("name", w.WCHAR * 256),
                ("path", w.WCHAR * 260)]


def loaded(pid):
    snapshot = w.HANDLE(kernel.CreateToolhelp32Snapshot(8, pid))
    if snapshot.value == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        item = Module(size=c.sizeof(Module))
        check(kernel.Module32FirstW(snapshot, c.byref(item)))
        paths = {}
        while True:
            if item.name.lower() in ("wet.exe", "wet.dll", "d3d12.dll", "d3d12core.dll", "dxcompiler.dll"):
                paths[item.name.lower()] = item.path
            if not kernel.Module32NextW(snapshot, c.byref(item)):
                return paths
    finally:
        kernel.CloseHandle(snapshot)


def stage(folder, entry, report):
    game = folder / "out/build/release"
    game.mkdir(parents=True)
    for src in [ROOT / entry, BUILD / "WET.exe", *BUILD.glob("*.dll")]:
        dst = (folder if src.parent == ROOT else game) / src.name
        shutil.copy2(src, dst)
        sha = digest(dst)
        if digest(src) != sha:
            raise RuntimeError(f"Copy mismatch: {src}")
        report["sha256"][src.name] = sha
    if b"WET_PAD\0" in (game / "WET.exe").read_bytes():
        raise RuntimeError("Replay host in normal build")
    if (game / "WET.exe").stat().st_mtime_ns >= (game / "WET.dll").stat().st_mtime_ns:
        raise RuntimeError("Guest DLL is stale")
    # Only the read-only disc tree is shared. All mutable paths start empty.
    disc = ROOT / "assets/disc"
    (folder / "assets").mkdir()
    _winapi.CreateJunction(str(disc), str(folder / "assets/disc"))
    for name in ("startmenu.lu", "pausemenu.lu", "global.lu", "extracontent.lu"):
        rel = Path("assets/pc/lu0") / name
        copy_seed(ROOT, rel, folder, report["sha256"])
    xex = folder / "assets/disc/default.xex"
    report.update(content=str(xex.resolve()), xex_sha256=digest(xex), entry=str(folder / entry),
                  entry_cwd=str(folder), expected_game_cwd=str(game))
    if report["xex_sha256"] != "55160c0ff325e8bca46c879126920ef4e108aeedd1a90d71fc373545b4c5bd9a":
        raise RuntimeError("Unsupported WET XEX")
    (game / "settings.toml").write_text("""display_mode = "windowed"
width = 1280
height = 720
renderer = "d3d12"
fps_cap = 60
async_shaders = false
master_volume = 0
pause_on_focus_loss = false
player1 = "keyboard"
player2 = "none"
player3 = "none"
player4 = "none"
""", encoding="ascii")
    return game


def unmount(folder):
    # Remove only our temporary junction, so archived test trees never include the disc.
    link = folder / "assets/disc"
    if link.is_junction() and link.parent.resolve() == folder / "assets" and folder.parent == TESTS:
        if link.resolve() != ROOT / "assets/disc":
            raise RuntimeError("Unexpected test junction target")
        link.rmdir()


def windows(desktop):
    found = []

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        hwnd = w.HWND(hwnd)
        if user.IsWindowVisible(hwnd):
            owner, name, title = w.DWORD(), c.create_unicode_buffer(256), c.create_unicode_buffer(256)
            user.GetWindowThreadProcessId(hwnd, c.byref(owner))
            user.GetClassNameW(hwnd, name, len(name))
            user.GetWindowTextW(hwnd, title, len(title))
            found.append((owner.value, name.value, title.value, hwnd.value))
        return True

    c.set_last_error(0)
    if not user.EnumDesktopWindows(desktop, visit, 0) and c.get_last_error():
        raise c.WinError(c.get_last_error())
    return found


def post(hwnd, pid, msg, wp=0, lp=0):
    owner = w.DWORD()
    user.GetWindowThreadProcessId(w.HWND(hwnd), c.byref(owner))
    if pid != owner.value:
        raise RuntimeError("Unexpected window owner")
    check(user.PostMessageW(w.HWND(hwnd), msg, wp, lp))


def press(hwnd, pid, key):
    scan = user.MapVirtualKeyW(key, 0) << 16
    post(hwnd, pid, 0x100, key, scan | 1)
    post(hwnd, pid, 0x101, key, scan | 0xC0000001)
    time.sleep(.14)


def stop(handle, name, report):
    if kernel.WaitForSingleObject(handle, 15000) != 0:
        raise TimeoutError(f"{name} did not close")
    code = w.DWORD()
    check(kernel.GetExitCodeProcess(handle, c.byref(code)))
    report[name + "_exit"] = code.value
    if code.value:
        raise RuntimeError(f"{name} exit {code.value}")


def run(folder, game, gui, report, *, args=(), environment=None, setup=None, capture_ms=(6000,), data=None):
    desktop_name = "WET-" + uuid.uuid4().hex
    desktop = w.HANDLE(check(user.CreateDesktopW(desktop_name, None, None, 0, 0x1FF, None)))
    job = w.HANDLE(check(kernel.CreateJobObjectW(None, None)))
    proc, handle, child = Process(), None, None
    launcher = window = None
    try:
        # Opening a second launcher would activate the first on its own desktop.
        existing = kernel.OpenMutexW(0x100000, False, r"Local\XEXRecomp.WET.Launcher")
        if existing or c.get_last_error() != 2:
            if existing:
                kernel.CloseHandle(w.HANDLE(existing))
            raise RuntimeError("Cannot confirm launcher is closed")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("WET_", "REXLIVELESS_", "XEX_"))}
        # A nonempty relative capture directory resolves from the child's working
        # directory, independently of the paths derived from app::ExeDir().
        env.update(WET_REXLIVELESS="1", REXLIVELESS_SERVER="http://127.0.0.1:1396",
                   SDL_AUDIO_DRIVER="dummy", XEX_CAPTURE_DIR="cwd-probe")
        if environment is not None:
            env = environment
        block = c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(env.items(), key=lambda x: x[0].upper())) + "\0")
        info = Startup(cb=c.sizeof(Startup), desktop=desktop_name)
        command = c.create_unicode_buffer(subprocess.list2cmdline([report["entry"], *args])) if args else None
        check(kernel.CreateProcessW(report["entry"], command, None, None, False, subprocess.CREATE_NO_WINDOW | 0x404,
                                    block, str(folder), c.byref(info), c.byref(proc)))
        handle = w.HANDLE(proc.process)
        try:
            check(kernel.AssignProcessToJobObject(job, handle))
            if kernel.ResumeThread(w.HANDLE(proc.thread)) == -1:
                raise c.WinError(c.get_last_error())
        except Exception:
            kernel.TerminateProcess(handle, 124)
            raise
        finally:
            kernel.CloseHandle(w.HANDLE(proc.thread))
        report.update(entry_pid=proc.pid, desktop=desktop_name)
        start = time.monotonic()
        while not window and time.monotonic() - start < 40:
            if kernel.WaitForSingleObject(handle, 80) != 258:
                raise RuntimeError("Entry point exited before game boot")
            report["windows"] = windows(desktop)
            for pid, name, title, hwnd in report["windows"]:
                if name == "#32770":
                    raise RuntimeError(f"Unexpected dialog: {title}")
                if gui and pid == proc.pid and title in ("Wet: Wetter Edition", "WET • PC Recompilation") and not launcher:
                    launcher = hwnd
                    if setup:
                        keys = setup(launcher, proc.pid, desktop, handle)
                        start = time.monotonic()
                    else:
                        # The optional Skip intro logos setting adds one row above Diagnostics.
                        has_skip = "skip_intro=1".encode("utf-16-le") in Path(report["entry"]).read_bytes()
                        keys = (40, 40, 13) + (40,) * (3 if has_skip else 2) + (13, 27, 38, 38, 13)
                    time.sleep(.7)
                    # Settings / diagnostics / Back / Play, sent only to this private WPF window.
                    for key in keys:
                        press(launcher, proc.pid, key)
                        if setup and key == 27:
                            time.sleep(1.5)  # Portable readiness checks finish asynchronously.
                elif name == "WET":
                    child = w.HANDLE(check(kernel.OpenProcess(0x101000, False, pid)))
                    inside = w.BOOL()
                    check(kernel.IsProcessInJob(child, job, c.byref(inside)))
                    if not inside.value:
                        raise RuntimeError("Window does not belong to the private launch job")
                    window = hwnd
                    report.update(game_pid=pid, window_after=time.monotonic() - start)
                    break
        if not window:
            raise TimeoutError(f"No private WET game window: {report.get('windows')}")
        if gui:
            report["launcher_minimized"] = bool(user.IsIconic(w.HWND(launcher)))
        ready = time.monotonic()
        for target in capture_ms:
            remaining = max(0, target - int((time.monotonic() - ready) * 1000))
            if kernel.WaitForSingleObject(child, remaining) != 258:
                raise RuntimeError("Game exited before frame capture")
            modules = report["loaded_modules"] = loaded(report["game_pid"])
            for name, directory in (("wet.exe", game), ("wet.dll", data or game)):
                if Path(modules[name]) != directory / name:
                    raise RuntimeError(f"Wrong module: {modules[name]}")
            press(window, report["game_pid"], 0x72)
        if kernel.WaitForSingleObject(child, 2400) != 258:
            raise RuntimeError("Game exited before close request")
        post(window, report["game_pid"], 0x10)
        report["wm_close"] = True
        stop(child, "game", report)
        if gui:
            # Refresh runs on the launcher's one-second dispatcher timer.
            # Observe restoration, allowing for a delayed tick under GPU load.
            stopped = time.monotonic()
            while user.IsIconic(w.HWND(launcher)) and time.monotonic() - stopped < 6:
                time.sleep(.1)
            report["restore_wait"] = time.monotonic() - stopped
            report["launcher_restored"] = bool(user.IsWindowVisible(w.HWND(launcher)) and
                                               not user.IsIconic(w.HWND(launcher)))
            post(launcher, proc.pid, 0x10)
        stop(handle, "entry", report)
    finally:
        if handle and kernel.WaitForSingleObject(handle, 0) == 258:
            if window:
                try:
                    post(window, report["game_pid"], 0x10)
                except (OSError, RuntimeError):
                    pass
            if launcher:
                try:
                    post(launcher, proc.pid, 0x10)
                except (OSError, RuntimeError):
                    pass
            kernel.WaitForSingleObject(handle, 3000)
        if not {"entry_exit", "game_exit"}.issubset(report):
            kernel.TerminateJobObject(job, 124)
            report["job_cleanup"] = True
        for obj in (child, handle, job):
            if obj:
                kernel.CloseHandle(obj)
        user.CloseDesktop(desktop)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry", choices=["launcher", "direct"])
    args = parser.parse_args()
    gui = args.entry == "launcher"
    entry = "WET Launcher.exe" if gui else "Play WET.exe"
    folder = TESTS / (args.entry + "-" + uuid.uuid4().hex[:10])
    if folder.resolve().parent != TESTS:
        raise RuntimeError("Redirected test path")
    folder.mkdir(parents=True)
    print(folder, flush=True)
    report = dict(status="failed", sha256={})
    try:
        game = stage(folder, entry, report)
        run(folder, game, gui, report)
        frames = report["frames"] = [str(f) for f in game.glob("cwd-probe/frame_*/present.bmp")]
        if len(frames) != 1 or Path(frames[0]).stat().st_size <= 54:
            raise RuntimeError("Missing relative F3 capture in the expected game working directory")
        report["cwd_proven_by_relative_capture"] = str(Path(frames[0]).parents[2])
        report["cache"] = [str(f.name) for f in (game / "cache").glob("*")]
        if "d3d12core.dll" not in report["loaded_modules"] or "pipelines.bin" not in report["cache"]:
            raise RuntimeError("No D3D12 pipeline evidence")
        log = game / "logs/wet.log"
        text = log.read_text(errors="replace")
        for expected in ("master_volume = 0", "default.xex SHA1 52a5c9f3a56de95584dd835475ff74b4d15e0cda",
                         "D3D12 adapter:", "local profile active", "boot: title 425307DB", "Exit (0)"):
            if expected not in text:
                raise RuntimeError(f"Missing diagnostic: {expected}")
        report["renderer"] = next(line.split("] ", 1)[-1] for line in text.splitlines() if "D3D12 adapter:" in line)
        if gui and not (report["launcher_minimized"] and report["launcher_restored"]):
            raise RuntimeError("Launcher state transition missing")
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        (folder / "run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        unmount(folder)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
