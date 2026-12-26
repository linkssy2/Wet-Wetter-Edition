"""Inventory an Xbox disc and extract default.xex or all files, without changing it."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile


sys.path.insert(0, str(Path(__file__).resolve().parent))
from xdvdfs import MAGIC, SECTOR, destination, extract_file, inventory, read_at


def xex_libraries(data):
    if len(data) < 24 or data[:4] != b"XEX2":
        raise ValueError("Extracted executable is not XEX2")
    count = struct.unpack_from(">I", data, 20)[0]
    if 24 + count * 8 > len(data):
        raise ValueError("XEX optional headers exceed file bounds")
    libraries = []
    for index in range(count):
        key, offset = struct.unpack_from(">II", data, 24 + index * 8)
        if key != 0x000200FF:
            continue
        if offset + 4 > len(data):
            raise ValueError("XEX library table exceeds file bounds")
        size = struct.unpack_from(">I", data, offset)[0]
        if size < 4 or (size - 4) % 16 or offset + size > len(data):
            raise ValueError("Invalid XEX library version table")
        for pos in range(offset + 4, offset + size, 16):
            name, major, minor, build, flags = struct.unpack_from(">8sHHHH", data, pos)
            libraries.append({"name": name.rstrip(b"\x00").decode("ascii"), "major": major,
                              "minor": minor, "build": build, "flags": flags})
    return libraries


def self_test():
    disc = bytearray(36 * SECTOR)
    volume = 32 * SECTOR
    disc[volume:volume + 20] = MAGIC
    disc[volume + 0x7EC:volume + SECTOR] = MAGIC
    struct.pack_into("<II", disc, volume + 20, 33, 64)
    struct.pack_into("<HHIIBB", disc, 33 * SECTOR, 0, 0, 34, 4, 0x20, 11)
    disc[33 * SECTOR + 14:33 * SECTOR + 25] = b"default.xex"
    disc[34 * SECTOR:34 * SECTOR + 4] = b"XEX2"
    result = inventory(io.BytesIO(disc), len(disc))
    assert result["entries"] == [{"path": "default.xex", "offset": 34 * SECTOR, "size": 4, "directory": False}]
    for position, value in ((33 * SECTOR + 4, 1000), (33 * SECTOR + 2, 1)):
        broken = bytearray(disc)
        struct.pack_into("<I" if position == 33 * SECTOR + 4 else "<H", broken, position, value)
        try:
            inventory(io.BytesIO(broken), len(broken))
        except ValueError:
            pass
        else:
            raise AssertionError("Malformed extent or node was accepted")
    broken = bytearray(disc)
    broken[33 * SECTOR + 14:33 * SECTOR + 25] = b"../evil.xex"
    try:
        inventory(io.BytesIO(broken), len(broken))
    except ValueError:
        pass
    else:
        raise AssertionError("Unsafe path was accepted")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for bad in ("../escape", "sub/../../escape", "C:/escape", "sub\\escape", "NUL", "sub/file."):
            try:
                destination(root, bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Unsafe output path accepted: {bad}")
        target = destination(root, "sub/file.bin")
        entry = {"path": "sub/file.bin", "offset": 0, "size": 4}
        for _ in range(2):
            assert extract_file(io.BytesIO(b"test"), entry, target) == hashlib.sha256(b"test").hexdigest()
        try:
            extract_file(io.BytesIO(b"oops"), entry, target)
        except FileExistsError:
            assert target.read_bytes() == b"test"
        else:
            raise AssertionError("Different existing file was overwritten")
        assert not list(target.parent.glob(".xdvdfs-*"))
        if os.name == "nt":
            raced = destination(root, "sub/raced.bin")
            rename = os.rename
            def create_then_rename(source, target):
                target.write_bytes(b"mine")
                return rename(source, target)
            os.rename = create_then_rename
            try:
                try:
                    extract_file(io.BytesIO(b"test"), entry, raced)
                except FileExistsError:
                    assert raced.read_bytes() == b"mine"
                else:
                    raise AssertionError("Concurrent destination was overwritten")
            finally:
                os.rename = rename
            assert not list(raced.parent.glob(".xdvdfs-*"))
    print("XDVDFS self-test passed: bounds, malformed nodes, safe paths, extraction, equal-file reuse, mismatch refusal")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", nargs="?", type=Path)
    parser.add_argument("--output", type=Path, default=Path("assets/default.xex"))
    parser.add_argument("--report", type=Path, default=Path("evidence/extraction.json"))
    parser.add_argument("--all", action="store_true", help="Extract every file beside --output")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    if args.iso is None:
        if not args.self_test:
            parser.error("ISO is required unless --self-test is used")
        return
    if len({args.iso.resolve(), args.output.resolve(), args.report.resolve()}) != 3:
        raise ValueError("ISO, output executable, and report must be different files")
    with args.iso.open("rb") as source:
        total = args.iso.stat().st_size
        report = inventory(source, total)
        entry = next((e for e in report["entries"] if e["path"].casefold() == "default.xex" and not e["directory"]), None)
        if entry is None:
            raise ValueError("No root default.xex in image")
        data = read_at(source, total, entry["offset"], entry["size"])
        libraries = xex_libraries(data)
        if args.all:
            root = args.output.parent.resolve()
            targets = [(item, destination(root, item["path"])) for item in report["entries"]]
            if any(target in (args.iso.resolve(), args.report.resolve()) for _, target in targets):
                raise ValueError("An extracted file would collide with the ISO or report")
            for item, target in targets:
                if item["directory"]:
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    item["sha256"] = extract_file(source, item, target)
                    print(f"{item['path']}: {item['size']} bytes, SHA256 {item['sha256']}", flush=True)
        else:
            extract_file(source, entry, args.output)
    report.update({"iso": str(args.iso.resolve()), "iso_size": total,
                   "output": str(args.output.resolve()), "sha256": hashlib.sha256(data).hexdigest(),
                   "sha1": hashlib.sha1(data).hexdigest(), "libraries": libraries})
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "entries"}, indent=2))
    print(f"Inventoried {len(report['entries'])} entries; report: {args.report}")


if __name__ == "__main__":
    main()
