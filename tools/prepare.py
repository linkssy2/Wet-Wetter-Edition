"""Verify the supported WET disc, or install missing files under assets/disc."""
import argparse
from contextlib import nullcontext
import hashlib
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import extract_xdvdfs as dvd

MANIFEST = ROOT / "config/disc.sha256"
DISC = ROOT / "assets/disc"
IDENTITY = "WET 425307DB, media 666E3BB8, revision 3"


def manifest():
    raw = MANIFEST.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != "6c4f86dae6c584ea2b6102dade061eb0f8f22b447a3518b8ea1b16b8772ff353":
        raise ValueError("Restore the original config/disc.sha256 before preparing WET.")
    files = {}
    for line in raw.decode("ascii").splitlines():
        digest, size, name = line.split(" ", 2)
        files[name] = (int(size), digest)
    return files


def check_xex(data):
    if data[:4] != b"XEX2" or len(data) < 24:
        raise ValueError("Invalid default.xex")
    count = struct.unpack_from(">I", data, 20)[0]
    if count <= (len(data) - 24) // 8:
        for i in range(count):
            key, offset = struct.unpack_from(">II", data, 24 + 8 * i)
            if key == 0x40006 and offset + 24 <= len(data):
                if struct.unpack_from(">IIII", data, offset) == (0x666E3BB8, 3, 3, 0x425307DB):
                    return
    raise ValueError(f"Expected {IDENTITY}.")


def verify(stream, name, expected):
    remaining, digest = expected
    h = hashlib.sha256()
    while remaining:
        chunk = stream.read(min(remaining, dvd.CHUNK))
        if not chunk:
            raise ValueError(f"Truncated file: {name}")
        if name == "default.xex" and remaining == expected[0]:
            check_xex(chunk)
        h.update(chunk)
        remaining -= len(chunk)
    if h.hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {name}")


def progress(action, files):
    cancel = os.environ.get("WET_CANCEL_FILE")
    done, total, last = 0, sum(size for size, _ in files.values()), -1
    for name, expected in files.items():
        if cancel and os.path.exists(cancel):
            raise InterruptedError("Cancelled. Verified files are safe to reuse.")
        percent = 100 * done // max(total, 1)
        if percent > last:
            print(f"{action} {percent}%")
            last = percent
        yield name, expected
        done += expected[0]
    print(f"{action} 100%")


def verify_iso(path, files):
    with path.open("rb") as source:
        entries = dvd.inventory(source, os.fstat(source.fileno()).st_size)["entries"]
        rows = {e["path"]: e for e in entries if not e["directory"]}
        if rows.keys() != files.keys() or any(rows[n]["size"] != size for n, (size, _) in files.items()):
            raise ValueError(f"Incorrect file list or sizes. Expected {IDENTITY}.")
        for name, expected in progress(f"Verifying {path.name}", files):
            source.seek(rows[name]["offset"])
            verify(source, name, expected)
    return rows


def select_iso(root, files):
    matches, errors = [], []
    for folder in (root, root / "assets"):
        for path in sorted(folder.glob("*.iso")):
            if not path.is_file():
                continue
            try:
                matches.append((path, verify_iso(path, files)))
            except ValueError as error:
                errors.append(f"{path.name}: {error}")
    if not matches:
        raise ValueError("\n".join(errors) or "No ISO found. Place the WET disc image in assets.")
    if len(matches) != 1:
        raise ValueError("Multiple verified WET images. Leave only one in the project root or assets.")
    return matches[0]


def target(name, folder=None):
    folder = DISC if folder is None else folder
    path = dvd.destination(folder, name)
    if path != folder / name:
        raise ValueError(f"Redirected disc path: {name}")
    return path


def installed(files, allow_missing=False, folder=None):
    missing = {}
    for name, expected in progress("Checking installed files", files):
        path = target(name, folder)
        if not path.exists() and allow_missing:
            missing[name] = expected
            continue
        if not path.is_file() or path.stat().st_size != expected[0]:
            raise ValueError(f"Missing or incorrect size: {path}")
        with path.open("rb") as source:
            verify(source, name, expected)
    return missing


def install(path, rows, files):
    # Check all conflicts before publishing any new files.
    missing = installed(files, allow_missing=True)
    if not missing:
        print("All installed files verified. No changes needed.")
        return
    DISC.mkdir(parents=True, exist_ok=True)
    source_file = path.open("rb") if rows is not None else nullcontext()
    with source_file as source, tempfile.TemporaryDirectory(dir=DISC, prefix=".wet-") as temp:
        staged = Path(temp) / "file"
        for name, expected in progress("Installing WET", missing):
            if source is None:
                shutil.copyfile(target(name, path), staged)
                if staged.stat().st_size != expected[0]:
                    raise ValueError(f"Source size changed during install: {name}")
                with staged.open("rb") as stream:
                    verify(stream, name, expected)
            elif dvd.extract_file(source, rows[name], staged) != expected[1]:
                raise ValueError(f"Source changed during install: {name}. Verify the ISO again.")
            dest = target(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dvd.publish_noreplace(staged, dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--verify", action="store_true", help="verify an ISO without installing")
    checks.add_argument("--verify-files", action="store_true", help="verify the extracted files only")
    args = parser.parse_args()
    files = manifest()
    if args.verify_files:
        installed(files)
    else:
        path, rows = select_iso(ROOT, files)
        if not args.verify:
            install(path, rows, files)
    print(f"{IDENTITY}. Verified {len(files):,} files.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
