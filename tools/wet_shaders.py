"""Extract WET Xenos programs from verified player disc archives for local setup."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from portable_compile import XEX_SHA256
from wet_archive import BLOCK

INPUT_SHA256 = "f3b644eeab15c458686b310e1d26884ff93d994b38a5e1fe824ccd63ab19cda9"


def _check_cancel():
    signal = os.environ.get("WET_CANCEL_FILE")
    if signal and Path(signal).exists():
        raise InterruptedError("WET shader extraction cancelled.")


def _header(file):
    front = file.read(0x48)
    if len(front) != 0x48 or front[:4] != b"\x03x36":
        return None
    compression, directory, payload = struct.unpack_from(">II4xI", front, 0x34)
    start = 0x20 + payload
    if not len(front) <= start < 0x1000000:
        raise ValueError(f"Invalid WET archive header in {file.name}")
    data = front + file.read(start - len(front))
    kind, total, size, count = struct.unpack_from(">4I", data, 0x20 + compression)
    if not kind or not size:
        return None
    sizes = struct.unpack_from(f">{count}I", data, 0x20 + compression + 24)
    records, num = struct.unpack_from(">II", data, 0x20 + directory)
    records += 0x20
    if records + 24 * num > len(data) or kind != 2 or size != BLOCK or count != (total + BLOCK - 1) // BLOCK:
        raise ValueError(f"Invalid WET archive tables in {file.name}")
    return start, sizes, total, struct.iter_unpack(">6I", data[records:records + 24 * num])


def _select(disc, resource_type=0x0420002F):
    # Many levels repeat the same resource. Prefer copies sharing an LZX
    # block with other shaders and retain the recipe's archive/offset order.
    copies = defaultdict(list)
    density = Counter()
    for path in sorted(disc.glob("lu[01]/*.lu")):
        _check_cancel()
        if path.resolve() != path:
            raise ValueError(f"Unexpected redirected WET archive {path}")
        with path.open("rb") as file:
            header = _header(file)
        if not header:
            continue
        _, _, total, records = header
        for uid, kind, _, length, offset, _ in records:
            if kind != resource_type or offset == 0xffffffff:
                continue
            if offset + length > total:
                raise ValueError(f"Invalid WET shader resource in {path}")
            key = path, offset // BLOCK, (offset + length - 1) // BLOCK
            copies[uid].append((*key, offset, length))
            density[key] += 1

    def rank(item):
        return -density[item[:3]], item[2] - item[1], item[0].name

    grouped = defaultdict(list)
    for path, first, last, offset, length in sorted(min(rows, key=rank) for rows in copies.values()):
        if length:
            grouped[path].append((first, last, offset, length))
    return list(grouped.items())


def _decode(helper, path, records):
    _check_cancel()
    lines = []
    if records:
        with path.open("rb") as file:
            start, sizes, total, _ = _header(file)
        # Each requested block is decoded once. Translate the shader spans to
        # offsets in the compact array of selected blocks, retaining order.
        blocks = sorted({i for first, last, _, _ in records for i in range(first, last + 1)})
        lines.append(f"{len(blocks)} {len(records)}")
        offsets = {}
        for i, index in enumerate(blocks):
            offsets[index] = i * BLOCK
            lines.append(f"{start + sum(sizes[:index])} {sizes[index]} {min(BLOCK, total - index * BLOCK)}")
        for first, _, offset, length in records:
            lines.append(f"{offsets[first] + offset % BLOCK} {length}")
    child = subprocess.run([helper, path], input="\n".join(lines).encode("ascii"), capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    _check_cancel()
    if child.returncode:
        raise ValueError(f"WET shader extraction failed in {path.name} ({child.returncode}).")
    return child.stdout


def write_inputs(assets: Path, dest: Path, variants: Path | None = None, *, helper: Path | None = None) -> None:
    """Create shader-inputs.dat atomically. variants is for offline recipe generation."""
    _check_cancel()
    disc = (assets / "disc").resolve()
    if not helper:
        helper = assets.resolve().parent / "game/compiler/wet_extract.exe"
    if helper.resolve() != helper.absolute() or not helper.is_file():
        raise FileNotFoundError("Restore game/compiler/wet_extract.exe from the WET package.")
    xex = disc / "default.xex"
    if xex.resolve() != xex or xex.stat().st_size != 22364160 or hashlib.sha256(xex.read_bytes()).hexdigest() != XEX_SHA256:
        raise ValueError("Expected WET's supported base disc default.xex.")
    if dest.resolve().is_relative_to(disc) or variants and variants.resolve().is_relative_to(disc):
        raise ValueError("Choose a shader destination outside the WET disc.")
    # Keep the program order pinned to the indices in the local shader recipe.
    jobs = _select(disc) + [(xex, None)] + _select(disc, 0x04800018) + _select(disc, 0x04200029)
    results = [None] * len(jobs)
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        pending = {pool.submit(_decode, helper, *job): i for i, job in enumerate(jobs)}
        for done, task in enumerate(as_completed(pending), 1):
            results[pending[task]] = task.result()
            if 20 * done // len(jobs) != 20 * (done - 1) // len(jobs):
                print(f"Extracting WET shaders {100 * done // len(jobs)}%", flush=True)
    unique = {}
    for data in results:
        pos = 0
        while pos < len(data):
            vpos, _, size = struct.unpack_from("<iII", data, pos)
            end = pos + 12 + size
            unique.setdefault(data[pos + 4:end], vpos)
            pos = end
    payload = b"".join(unique)
    if len(unique) != 5790 or hashlib.sha256(payload).hexdigest() != INPUT_SHA256:
        raise ValueError("WET shader inputs do not match the supported disc.")
    if variants is not None:
        from seed_cache import hash64
        variants.write_text("\n".join(f"{hash64(row[8:]):016x} {vpos} {1 - row[0]}"
                                      for row, vpos in unique.items()), encoding="ascii")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".wet-shaders-", dir=dest.parent) as tmp:
        staged = Path(tmp) / "shader-inputs.dat"
        staged.write_bytes(payload)
        _check_cancel()
        staged.replace(dest)
