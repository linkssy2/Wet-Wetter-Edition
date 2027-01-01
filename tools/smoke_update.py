"""Check live GitLab access, then exercise packaged WPF updates on an isolated loopback fixture."""
import argparse
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from hashlib import file_digest, sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_launcher import (ROOT, TESTS, Process, Startup, check, digest, kernel, post, press,
                            stop, user, windows)
from smoke_portable import PACKAGE, WRAPPER, layout, read, require
from release.check_updates import API, PROFILE, PROJECT, UNAVAILABLE, package_name, package_root


IDENTITY = "support/payload/release.json"
CHECKSUMS = "support/SHA256SUMS"
README = "support/Read me.md"
APP = "WET Launcher.exe"


def contents(archive):
    """Check every ZIP entry independently of the updater and keep its expected hashes."""
    root = archive.stem.removesuffix("-windows")
    with zipfile.ZipFile(archive) as z:
        hashes = {}
        seen = set()
        for entry in z.infolist():
            wrapper, _, name = entry.filename.partition("/")
            require(wrapper == root and name.casefold() not in seen and not re.search(r"[\\:]", name)
                    and all(part not in ("", ".", "..") for part in name.split("/")),
                    f"Unexpected or duplicate ZIP member {entry.filename}")
            seen.add(name.casefold())
            with z.open(entry) as stream:
                hashes[name] = file_digest(stream, "sha256").hexdigest()
        lines = z.read(f"{root}/{CHECKSUMS}").decode("utf-8").splitlines()
        expected = {f"{sha}  {name}" for name, sha in hashes.items() if name != CHECKSUMS}
        require(len(lines) == len(expected) and set(lines) == expected, "ZIP inventory differs from contents")
        meta = json.loads(z.read(f"{root}/{IDENTITY}"))
        require(meta["repo"] == PROFILE and re.fullmatch(r"\d+\.\d+(?:\.\d+)?", meta["version"]),
                "This local test requires the configured WET release and numeric version")
        require(root == package_root(meta["version"]) and archive.name == package_name(meta["version"]),
                "Archive name or inner folder does not match the release version")
        return hashes, meta


def fixture(archive, case, report, launchers=None):
    require(archive.name == PACKAGE, f"Expected {PACKAGE}")
    sha = digest(archive)
    sidecar = archive.with_suffix(".zip.sha256")
    checksums = read(sidecar if sidecar.is_file() else archive.with_name("SHA256SUMS.txt")).splitlines()
    require([row for row in checksums if row.endswith("  " + PACKAGE)] == [f"{sha}  {PACKAGE}"],
            "Source ZIP digest mismatch")
    original, meta = contents(archive)
    version = meta["version"]
    base, patch = (version + ".0" if version.count(".") == 1 else version).rsplit(".", 1)
    newer = f"{base}.{int(patch) + 1}"
    binaries = {APP, "Play WET.exe"} if launchers else set()
    future = case / "future" / package_name(newer)
    future_root = package_root(newer)
    future.parent.mkdir()
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(future, "x", zipfile.ZIP_DEFLATED, compresslevel=3) as dst:
        src.extractall(case)
        sums = []
        for name in sorted(original.keys() - {CHECKSUMS}):
            path = f"{WRAPPER}/{name}"
            data = src.read(path)
            if name == IDENTITY:
                data = (json.dumps(dict(meta, version=newer)) + "\n").encode()
            elif name == README:
                data += f"\nPrivate update test {newer}. Do not distribute.\n".encode()
            elif name in binaries:
                data = (launchers / name).read_bytes()
            sums.append(f"{sha256(data).hexdigest()}  {name}\n")
            dst.writestr(f"{future_root}/{name}", data)
        dst.writestr(f"{future_root}/{CHECKSUMS}", "".join(sums).encode())
    updated, current = contents(future)
    changed = {name for name in updated if updated[name] != original.get(name)}
    require(changed == {IDENTITY, CHECKSUMS, README} | binaries and original.keys() == updated.keys()
            and current == dict(meta, version=newer), "Unexpected private fixture changes")
    report.update(platform="Windows", channel="stable", asset=PACKAGE, version=version, archive=str(archive),
                  repo=meta["repo"], mirror=PROJECT,
                  sha256=sha, future=str(future), future_sha256=digest(future), next_version=newer,
                  changed=sorted(changed), entries=len(original))
    return original, updated


def seed(root):
    # Synthetic user data, deliberately outside the release inventory.
    files = {
        "game/hdd/hdd/Content/E000000000000001/425307DB/00000001/WET Save Game/CHKPTS.DAT": os.urandom(1024),
        "game/hdd/profile.bin": os.urandom(256),
        "game/cache/custom.data": os.urandom(512),
        "game/settings.toml": b'master_volume = 0\nfps_cap = 60\ndisplay_mode = "windowed"\nlanguage = 4\n',
        "support/launcher/preferences.ini": b"minimize=1\nskip_intro=1\nreduce=1\n",
        "assets/Personal notes.txt": b"Local test data\n",
    }
    for name, data in files.items():
        target = root / name
        require(target.resolve() == target, f"Redirected user file {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
    return {name: sha256(data).hexdigest() for name, data in files.items()}


def verify(root, expected, keep):
    layout(root)
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    require(actual - {"support/launcher/updates.log"} == expected.keys() | keep.keys(),
            "Unexpected files after update")
    for name, sha in (expected | keep).items():
        path = root / name
        require(path.resolve(strict=True) == path and digest(path) == sha, f"Unexpected content at {name}")
    return digest(root / CHECKSUMS)


@contextmanager
def feed(case, report):
    archive = Path(report["future"])
    tag = "v" + report["next_version"]
    commit = "a" * 40
    base = f"https://gitlab.com/{PROJECT}"
    size = archive.stat().st_size
    url = f"/gitlab.com/{PROJECT}/-/raw/{commit}/{tag}/{archive.name}?inline=false"
    pointer = f"/gitlab.com{API}/repository/files/{tag}%2F{archive.name}/raw?ref={commit}&lfs=false"
    metadata = (f"version https://git-lfs.github.com/spec/v1\noid sha256:{report['future_sha256']}\n"
                f"size {size}\n").encode()

    def offer(version, **flags):
        names = (package_name(version, "Linux"), package_name(version, "Windows"))
        links = [dict(name=name, url=f"{base}/-/raw/{commit}/{version}/{name}?inline=false") for name in names]
        return dict(tag_name=version, released_at="2026-01-10T00:00:00Z", upcoming_release=False,
                    _links={"self": f"{base}/-/releases/{version}"}, assets={"links": links}) | flags

    release = offer(tag)
    other = [offer("v99.3.0", draft=True), offer("v99.2.0", prerelease=True),
             offer("v99.1.0", released_at=None), offer("v99.0.0", upcoming_release=True),
             offer("v" + report["version"]), offer("v0.0.0")]
    report["offers"] = other + [release]
    events = report["requests"] = []
    state = {"phase": "current"}

    class Local(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            phase = state["phase"]
            event = {"phase": phase, "path": self.path}
            events.append(event)
            if self.path == f"/api.github.com/repos/{PROFILE}/releases?per_page=30":
                event["type"] = "github"
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]")
            elif self.path == f"/gitlab.com{API}/releases?per_page=30":
                event["type"] = "check"
                data = json.dumps(other if phase == "current" else other + [release]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == pointer and phase in ("bad", "retry"):
                event["type"] = "pointer"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(metadata)))
                self.end_headers()
                self.wfile.write(metadata)
            elif self.path == url and phase in ("bad", "retry"):
                event["type"] = "download"
                self.send_response(200)
                self.send_header("Content-Length", str(size))
                self.end_headers()
                sent = sha256()
                with archive.open("rb") as src:
                    while chunk := src.read(1 << 20):
                        if phase == "bad" and src.tell() == len(chunk):
                            chunk = bytes([chunk[0] ^ 1]) + chunk[1:]
                        sent.update(chunk)
                        self.wfile.write(chunk)
                event["sent_sha256"] = sent.hexdigest()
            else:
                event["type"] = "unexpected"
                self.send_error(404)

    with ThreadingHTTPServer(("127.0.0.1", 0), Local) as http:
        report["port"] = http.server_port
        require(digest(archive) == report["future_sha256"], "Private fixture changed")
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            yield state
        finally:
            http.shutdown()
            worker.join()


@contextmanager
def mock_transport(root, port, keep):
    # Isolated embedded Python loads DLLs before Lib. Supply only a test HTTP
    # package there. Never change a shipping file or ship a test URL switch.
    require(root.parent.parent == TESTS and root.name == WRAPPER, "Requires a disposable test install")
    kit = root / "support/payload/python"
    stub = kit / "DLLs/http"
    stub.mkdir()
    paths = []
    try:
        for name in ("__init__.py", "client.py"):
            dest = stub / name
            data = (kit / "Lib/http" / name).read_bytes()
            if name == "client.py":
                data += f"""
class HTTPSConnection(HTTPConnection):
    def __init__(self, host, timeout):
        self.origin = host
        super().__init__("127.0.0.1", {port}, timeout=timeout)
    def request(self, method, path, headers):
        if self.origin not in ("gitlab.com", "api.github.com") or method != "GET" or "Authorization" in headers:
            raise ValueError("Unexpected private test request")
        super().request(method, "/" + self.origin + path, headers=headers)
""".encode()
            dest.write_bytes(data)
            paths.append(dest)
            keep[dest.relative_to(root).as_posix()] = digest(dest)
        yield
    finally:
        for path in paths:
            path.unlink()
            keep.pop(path.relative_to(root).as_posix())
        stub.rmdir()


def drive(case, report, original, updated, private_feed):
    root = case / WRAPPER
    launcher = root / APP
    log = root / "support/launcher/updates.log"
    keep = seed(root)
    report["preserved"] = keep.copy()
    report["before"] = verify(root, original, keep)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("WET_", "RECOMPLAUNCHER", "REXLIVELESS_", "XEX_", "PYTHON", "PATH", "VIRTUAL_ENV"))}
    env.update(PATH=str(Path(os.environ["SystemRoot"]) / "System32"), WET_REXLIVELESS="0", SDL_AUDIO_DRIVER="dummy")
    payload = root / "support/payload"
    live = UNAVAILABLE if private_feed else f"Version {report['version']} is up to date."
    for mode, expected in (("standalone", live),
                           ("managed", "RecompLauncher manages updates for this installation.")):
        checked = subprocess.run([payload / "python/python.exe", "-I", "-B", "-X", "utf8", payload / "check_updates.py"],
                                 cwd=case, capture_output=True, timeout=30, encoding="utf-8",
                                 env=env if mode == "standalone" else dict(env, RECOMPLAUNCHER="1"),
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        report[mode] = dict(exit=checked.returncode, message=checked.stdout.strip())
        require(checked.returncode == 0 and checked.stdout.strip() == expected, checked.stderr or checked.stdout)
    desk = report["desktop"] = "WET-" + uuid.uuid4().hex
    desktop = w.HANDLE(check(user.CreateDesktopW(desk, None, None, 0, 0x1ff, None)))
    job = w.HANDLE(check(kernel.CreateJobObjectW(None, None)))
    first = second = None
    start = time.monotonic()
    offset = 0

    def wait_for(label, condition, timeout=45):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            result = condition()
            if result:
                age = round(time.monotonic() - start, 3)
                report.setdefault("timeline", []).append([age, label])
                print(age, label, flush=True)
                return result
            for _, cls, title, _ in windows(desktop):
                require(cls != "#32770", f"Unexpected launcher dialog {title}")
            time.sleep(.1)
        raise TimeoutError(f"Timed out at {label}. Latest update log: {read(log)[-480:]}")

    def find(old):
        for pid, cls, title, hwnd in windows(desktop):
            if pid != old and cls.startswith("HwndWrapper") and title in ("Wet: Wetter Edition", "WET • PC Recompilation"):
                h = w.HANDLE(check(kernel.OpenProcess(0x101000, False, pid)))
                try:
                    path = c.create_unicode_buffer(1024)
                    count, member = w.DWORD(len(path)), w.BOOL()
                    check(kernel.QueryFullProcessImageNameW(h, 0, path, c.byref(count)))
                    check(kernel.IsProcessInJob(h, job, c.byref(member)))
                    require(member.value and Path(path.value) == launcher, "Unexpected launcher window")
                    return pid, hwnd
                finally:
                    kernel.CloseHandle(h)

    def activate(window, label, marker, timeout=45):
        nonlocal offset
        pid, hwnd = window
        press(hwnd, pid, 13)
        wait_for(label, lambda: marker in read(log)[offset:], timeout)
        current = read(log)
        output = current[offset:]
        offset = len(current)
        time.sleep(.45)
        return output

    def settings(window):
        pid, hwnd = window
        time.sleep(2.5)
        # Wrap past Back, Open, Logs and Saves on clients with or without Game language.
        for key in (40, 40, 13, 38, 38, 38, 38, 38):
            press(hwnd, pid, key)

    try:
        lock = kernel.OpenMutexW(0x100000, False, r"Local\XEXRecomp.WET.Launcher")
        if lock or c.get_last_error() != 2:
            if lock:
                kernel.CloseHandle(w.HANDLE(lock))
            raise RuntimeError("Close the active launcher before this private run")
        with feed(case, report) as state, mock_transport(root, report["port"], keep):
            block = c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(env.items())) + "\0")
            startup, proc = Startup(cb=c.sizeof(Startup), desktop=desk), Process()
            check(kernel.CreateProcessW(str(launcher), None, None, None, False, subprocess.CREATE_NO_WINDOW | 0x404,
                                        block, str(case), c.byref(startup), c.byref(proc)))
            first = w.HANDLE(proc.process)
            try:
                check(kernel.AssignProcessToJobObject(job, first))
                require(kernel.ResumeThread(w.HANDLE(proc.thread)) != -1, "Unable to resume private launcher")
            except Exception:
                kernel.TerminateProcess(first, 124)
                raise
            finally:
                kernel.CloseHandle(w.HANDLE(proc.thread))
            report["original_pid"] = proc.pid
            window = wait_for("Original WPF window", lambda: find(None))
            require(window[0] == proc.pid, "Unexpected initial process")
            settings(window)
            current = activate(window, "Skipped non-stable and older offers", "CHECK READY")
            require(f"Version {report['version']} is up to date." in current and "update|" not in current,
                    "Expected the current release with no offer")
            tag = "v" + report["next_version"]
            for phase in ("bad", "retry"):
                state["phase"] = phase
                response = activate(window, f"Offered {tag} for {phase}", "INSTALL READY " + tag)
                require("update|" + tag in response, "Wrong offered version")
                if phase == "bad":
                    failed = activate(window, "Rejected damaged ZIP", "UPDATE FAILED", 120)
                    require(re.search("SHA-?256|hash|digest|checksum", failed, re.I), "Expected an integrity error")
                    require(kernel.WaitForSingleObject(first, 0) == 258, "Launcher closed on bad download")
                    report["after_bad"] = verify(root, original, keep)
                else:
                    staged = activate(window, "Verified ZIP and requested restart", "RESTARTING", 120)
                    require("PROGRESS 75" in staged and "PROGRESS 98" in staged and "restart" in staged,
                            "Installation progress or handoff missing")
            stop(first, "original", report)
            restarted = wait_for("Restarted WPF window", lambda: find(proc.pid), 120)
            report["new_pid"] = restarted[0]
            second = w.HANDLE(check(kernel.OpenProcess(0x101000, False, restarted[0])))
            status = f"Update result: Updated to WET {report['next_version']}."
            wait_for("Consumed restart result", lambda: status in read(log)
                     and not (log.parent / "update-result.txt").exists(), 20)
            report["after_good"] = verify(root, updated, keep)
            state["phase"] = "after"
            settings(restarted)
            after = activate(restarted, "No repeat offer", "CHECK READY")
            require(f"Version {report['next_version']} is up to date." in after and "update|" not in after,
                    "Expected the new version with no repeat offer")
            if report["version"] == "0.1" or tuple(map(int, report["version"].split("."))) >= (0, 1, 14):
                # The private future ZIP retains the candidate's language picker.
                pid, hwnd = restarted
                prefs = root / "game/settings.toml"
                press(hwnd, pid, 38)
                press(hwnd, pid, 39)
                wait_for("Changed French to German", lambda: "language = 3" in read(prefs).splitlines(), 5)
                press(hwnd, pid, 37)
                wait_for("Restored French", lambda: digest(prefs) == keep["game/settings.toml"], 5)
            post(restarted[1], restarted[0], 0x10)
            stop(second, "restarted", report)
            report["after_restart"] = verify(root, updated, keep)
            requests = report["requests"]
            require(not any(e["type"] == "unexpected" for e in requests), "Unexpected feed request")
            for phase in ("current", "bad", "retry", "after"):
                require(any(e["phase"] == phase and e["type"] == "check" for e in requests), f"No {phase} query")
                require(any(e["phase"] == phase and e["type"] == "github" for e in requests), f"No {phase} GitHub query")
                pointers = [e for e in requests if e["phase"] == phase and e["type"] == "pointer"]
                require(bool(pointers) == (phase in ("bad", "retry")), f"Unexpected {phase} LFS lookup")
            downloads = [e for e in requests if e["type"] == "download"]
            require([e["phase"] for e in downloads] == ["bad", "retry"]
                    and downloads[0]["sent_sha256"] != report["future_sha256"] == downloads[1]["sent_sha256"],
                    "Expected a damaged and then a valid transfer")
    finally:
        if "restarted_exit" not in report:
            kernel.TerminateJobObject(job, 124)
        for handle in (first, second, job):
            if handle:
                kernel.CloseHandle(handle)
        user.CloseDesktop(desktop)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="new private test name")
    parser.add_argument("--archive", type=Path, default=ROOT / "out/dist" / PACKAGE)
    parser.add_argument("--private-feed", action="store_true", help="expect a restricted feed before publication")
    parser.add_argument("--launchers", type=Path, help="include both freshly rebuilt launcher executables in the private update")
    args = parser.parse_args()
    case, evidence = TESTS / args.name, ROOT / "evidence/updater" / args.name
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,48}", args.name) and case.resolve() == case
            and evidence.resolve() == evidence and not case.exists(), "Choose a new private test name")
    evidence.mkdir(parents=True)
    case.mkdir(parents=True)
    report = dict(status="failed", case=str(case), transport="live anonymous check, loopback transport for update simulation")
    try:
        original, updated = fixture(args.archive.resolve(), case, report, args.launchers)
        drive(case, report, original, updated, args.private_feed)
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        log = case / WRAPPER / "support/launcher/updates.log"
        if log.is_file():
            shutil.copyfile(log, evidence / "updates.log")
        (evidence / "run.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(evidence, report["status"], flush=True)


if __name__ == "__main__":
    main()
